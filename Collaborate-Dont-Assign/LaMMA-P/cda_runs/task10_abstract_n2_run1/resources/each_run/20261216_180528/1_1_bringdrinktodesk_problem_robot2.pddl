(define (problem bringdrinktodesk_problem_robot2)
   (:domain robot2)
   (:objects
      robot2-robot - robot
      desk - object
      bedroom - object
      doorway - object
      drink - object ; Assuming 'drink' is an object that needs to be moved to the desk.
   )
   (:init 
     (at robot2-robot bedroom)
     (at-location drink kitchen) ; Assuming 'kitchen' is another location where the drink starts.
     (inaction robot2-robot)
   )
   (:goal 
     (and 
       (at-location drink desk) ; The goal is to have the drink at the desk.
       (inaction robot2-robot) ; The robot should end in an inactive state.
     )
   )
)