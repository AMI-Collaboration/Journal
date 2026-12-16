(define (problem tidy_up_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    robot2 - robot
    sink table bread tomato statue housePlant cup lamp laptop bed desk - object
    counterTop drawer fridge sinkBasin kitchen bedroom - object ; Locations and hidden objects' locations.
  )
  
  (:init
    ; Initial locations of robots:
    (at robot1 kitchen)
    (at robot2 bedroom)

    ; Visible objects in kitchen:
    (at-location sink kitchen)
    (at-location table kitchen)
    (at-location bread kitchen)
    (at-location tomato kitchen)
    (at-location statue kitchen)
    (at-location housePlant kitchen)
    
    ; Visible objects in bedroom:
    (at-location bed bedroom)
    (at-location desk bedroom)

    ; Hidden objects:
    ; These are not explicitly needed unless part of specific actions.
    
    ; Robots are not in action initially:
    (not(inaction robot1))
    (not(inaction robot2))
  )

  (:goal
    (and
      ; Goals for cleaning and tidying up:
      (cleaned robot1 sink)     ; Assuming cleaning involves these objects.
      (cleaned robot1 table)    
      ; Add more cleaned predicates if necessary.

      ; For tidying up bedroom:
      ; Assuming cleaning involves these objects.
      (cleaned robot2 bed)      
      (cleaned robot2 desk)     
      ; Add more cleaned predicates if necessary.
      
      
      )
   )
)