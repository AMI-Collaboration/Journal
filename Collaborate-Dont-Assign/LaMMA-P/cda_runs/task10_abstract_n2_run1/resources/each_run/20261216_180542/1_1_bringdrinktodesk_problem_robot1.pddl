(define (problem bringdrinktodesk_problem_robot1)
   (:domain robot1)
   (:objects
      robot1 - robot
      coffeeMachine - object
      coffee - object
      kitchen - object
      doorway - object
      desk - object ; Assuming there is a desk location where the drink needs to be brought.
   )
   (:init
     (at-location coffeeMachine kitchen)
     (at-location coffee coffeeMachine) ; Assuming the coffee initially at the coffee machine.
     (at robot1 doorway) ; Assuming robot1 starts at the doorway.
     (inaction robot1) ; Assuming robot1 starts in an inactive state.
   )
   (:goal
     (and
       (at-location coffee desk) ; The goal is to have the coffee at the desk.
       (cleaned robot1 coffee) ; Assuming we want to ensure that the coffee is cleaned by Robot1.
     )
   )
)