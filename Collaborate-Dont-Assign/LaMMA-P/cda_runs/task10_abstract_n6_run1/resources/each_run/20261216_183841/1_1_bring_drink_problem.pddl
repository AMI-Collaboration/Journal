(define (problem bring_drink_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    fridge - object
    wineBottle - object
    kitchen - object
    bedroom - object
    desk - object
  )
  (:init
    (at robot2 kitchen)
    (at-location fridge kitchen)
    (at-location wineBottle kitchen)
    (inaction robot2)
  )
  (:goal
    (and
      (holding robot2 wineBottle)
      (at robot2 bedroom)
      ; The predicate 'on-desk-drink' does not exist in the domain; 
      ; it should be replaced with a valid predicate or removed.
      ; Assuming the goal is to have the wine bottle at the desk:
      (at-location wineBottle desk) 
    )
  )
)